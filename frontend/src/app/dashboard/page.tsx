"use client";

/**
 * La portada del panel: el mes de la franquicia en una pantalla.
 *
 * Es lo primero que ve el dueño al entrar, y por eso no es una bandeja ni
 * una tabla larga: cuatro números, lo que hay que atender, y los últimos
 * movimientos. Todo lo demás está a un clic.
 *
 * No tiene endpoint propio a propósito. Se arma con las mismas llamadas que
 * alimentan Viajes, Comisiones y Reportes: una consulta más en el servidor
 * para repetir lo que ya se sabe calcular es deuda desde el primer día.
 */

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
} from "@remixicon/react";
import { RiArrowRightLine } from "@remixicon/react";
import { getReportes, getComisiones, getVentas, getProximos, getClientes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { paleta } from "@/lib/paleta";
import { useSesion } from "@/hooks/useSesion";
import { conEstimado, cuando, dinero, Equivalente, fecha, lineasDeDinero, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { Franja } from "@/components/franja-cargable";
import { EtapasClientes } from "@/components/etapas-clientes";
import { Avatar, PaisDestino, PilaDeAvatares } from "@/components/identidad";
import { RiFileList3Line, RiHandCoinLine, RiMoneyDollarCircleLine, RiPlaneLine } from "@remixicon/react";
import type { Cliente } from "@/components/tabla/columnas-clientes";
import { PageTransition } from "@/components/page-transition";
import { Badge } from "@/components/tremor/Badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/tremor/Select";
import { EsqueletoTarjetas, Fondo, SinDatos, Tarjeta, Vacio } from "@/components/tremor/shell";

// Las gráficas cargan aparte (arrastran `recharts`): la portada abre con sus tarjetas y tablas, y las gráficas llegan después.
const carga = () => <div className="h-56 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" />;
const AreaChart = dynamic(() => import("@/components/tremor/charts").then((m) => m.AreaChart), { ssr: false, loading: carga });
const BarList = dynamic(() => import("@/components/tremor/charts").then((m) => m.BarList), { ssr: false, loading: carga });
const CategoryBar = dynamic(() => import("@/components/tremor/charts").then((m) => m.CategoryBar), { ssr: false, loading: () => <div className="h-10 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" /> });
const Embudo = dynamic(() => import("@/components/tremor/charts").then((m) => m.Embudo), { ssr: false, loading: carga });
const LineaDeSalidas = dynamic(() => import("@/components/tremor/charts").then((m) => m.LineaDeSalidas), { ssr: false, loading: carga });
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRoot,
  TableRow,
} from "@/components/tremor/Table";

interface Viaje {
  id: number;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
  precio_venta: number | null;
  moneda: string;
  estatus: string;
  proveedor?: string;
  comision?: number | null;
  moneda_comision?: string;
  fecha_cierre?: string | null;
  tipo_cambio?: number | null;
  tipo_cambio_comision?: number | null;
  opcion_oculta?: boolean;   // otra opción del mismo viaje que no cuenta aparte
}

interface PorLiquidar {
  id: number;
  cliente_nombre: string;
  destino: string;
  precio_venta: number | null;
  moneda: string;
  tipo_cambio?: number | null;
  tipo_cambio_hoy?: number | null;
  fecha_limite_pago: string;
  abonado: number;
}

interface PorSalir {
  id: number;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
  comision: number | null;
  moneda_comision?: string;
  moneda: string;
}

interface Comision {
  mes: string;
  moneda: string;
  moneda_comision: string;
  viajes: number;
  vendido: number;
  comision: number;
  vendido_mxn_estimado: number | null;
  vendido_mxn_exacto: number | null;
  comision_mxn_estimado: number | null;
}

interface Resumen {
  clientes: Cliente[];
  viajes: Viaje[];
  comisiones: Comision[];
  porLiquidar: PorLiquidar[];
  porSalir: PorSalir[];
}

const VACIO: Resumen = {
  clientes: [], viajes: [], comisiones: [], porLiquidar: [], porSalir: [],
};

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  perdida: "error",
  cancelada: "error",
};

/** Las llamadas que arma esta pantalla, en una sola promesa. La conversión y el embudo se piden aparte porque dependen del periodo elegido. */
async function cargarResumen(): Promise<Resumen> {
  const [v, c, p, cl] = await Promise.all([getVentas(), getComisiones(), getProximos(), getClientes()]);
  return {
    clientes: cl,
    viajes: v,
    comisiones: c,
    porLiquidar: p?.por_liquidar ?? [],
    porSalir: p?.por_salir ?? [],
  };
}

/** Las operaciones del periodo por estatus (vendida, cotizada, perdida, cancelada). */
async function cargarEstatus(desde: string, hasta: string): Promise<Record<string, number>> {
  const r = await getReportes({ desde, hasta });
  const cuentas: Record<string, number> = {};
  for (const x of r?.por_estatus ?? []) cuentas[x.estatus] = x.n;
  return cuentas;
}

// El periodo de las tarjetas lo elige quien mira; por omisión, el mes en curso
// (aunque no tenga ventas todavía: mostrar el último mes que sí tiene obligaba
// a explicar de qué mes era la cifra).
type Periodo = "este-mes" | "mes-pasado" | "este-anio" | `mes:${string}`;   // `mes:2026-08`: cualquier otro mes
const PERIODOS: { id: Periodo; etiqueta: string; pie: string }[] = [
  { id: "este-mes", etiqueta: "Este mes", pie: "este mes" },
  { id: "mes-pasado", etiqueta: "Mes pasado", pie: "el mes pasado" },
  { id: "este-anio", etiqueta: "Este año", pie: "este año" },
];

function mesDe(fecha: Date) {
  return `${fecha.getFullYear()}-${String(fecha.getMonth() + 1).padStart(2, "0")}`;
}

export default function ResumenPage() {
  const { restringido, permisos, nombre, franquicia } = useSesion();
  const router = useRouter();
  // El staff sin permiso de «ver todo» no ve el resumen de la franquicia: lo que le toca son sus viajes.
  useEffect(() => {
    if (restringido && !permisos.ver_todo) router.replace("/dashboard/viajes");
  }, [restringido, permisos.ver_todo, router]);
  const { datos, cargando } = useDatos(cargarResumen, VACIO);
  const { clientes, viajes, comisiones, porLiquidar, porSalir } = datos;

  const [periodo, setPeriodo] = useState<Periodo>("este-mes");
  const hoy = new Date();
  const esteMes = mesDe(hoy);
  const mesPasado = mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1));
  const otroMes = periodo.startsWith("mes:") ? periodo.slice(4) : "";
  const mesesConDatos = [...new Set(comisiones.map((c) => c.mes))].sort().reverse();
  const delPeriodo = comisiones.filter((c) =>
    periodo === "este-mes"
      ? c.mes === esteMes
      : periodo === "mes-pasado"
        ? c.mes === mesPasado
        : otroMes
          ? c.mes === otroMes
          : c.mes.startsWith(String(hoy.getFullYear()))
  );
  const comisionMes = sumarPorMoneda(delPeriodo, (c) => c.comision, (c) => c.moneda_comision);
  const vendidoMes = sumarPorMoneda(delPeriodo, (c) => c.vendido, (c) => c.moneda);
  const viajesMes = delPeriodo.reduce((s, c) => s + (c.viajes || 0), 0);
  const pie = otroMes ? `en ${mes(otroMes)}` : PERIODOS.find((p) => p.id === periodo)?.pie ?? "";
  const nombrePeriodo = otroMes
    ? mes(otroMes)
    : periodo === "este-mes" ? mes(esteMes) : periodo === "mes-pasado" ? mes(mesPasado) : String(hoy.getFullYear());

  // El cambio contra el periodo anterior, medido de la lista de ventas (no de las filas por mes) para poder comparar el mes en curso
  // contra el MISMO tramo del mes pasado y no contra el mes completo. Los dos lados salen de la misma lista, en pesos al tipo de
  // cambio del día de la venta; sin tipo de cambio, una venta en otra moneda cuenta cero. La lista trae las últimas 500 operaciones.
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const hastaDia = (anio: number, mesBase: number, dia: number) => iso(new Date(anio, mesBase, Math.min(dia, new Date(anio, mesBase + 1, 0).getDate())));
  const [anioP, mesP] = otroMes ? otroMes.split("-").map(Number) : [0, 0];
  const ventana = (() => {
    const hoyIso = iso(hoy);
    if (periodo === "este-mes") {
      return { desde: iso(new Date(hoy.getFullYear(), hoy.getMonth(), 1)), hasta: hoyIso, ad: iso(new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1)), ah: hastaDia(hoy.getFullYear(), hoy.getMonth() - 1, hoy.getDate()), contra: "Contra los mismos días del mes pasado" };
    }
    if (periodo === "este-anio") {
      return { desde: `${hoy.getFullYear()}-01-01`, hasta: hoyIso, ad: `${hoy.getFullYear() - 1}-01-01`, ah: hastaDia(hoy.getFullYear() - 1, hoy.getMonth(), hoy.getDate()), contra: "Contra los mismos días del año pasado" };
    }
    const base = periodo === "mes-pasado" ? new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1) : new Date(anioP, mesP - 1, 1);
    return {
      desde: iso(base), hasta: iso(new Date(base.getFullYear(), base.getMonth() + 1, 0)),
      ad: iso(new Date(base.getFullYear(), base.getMonth() - 1, 1)), ah: iso(new Date(base.getFullYear(), base.getMonth(), 0)), contra: "Contra el mes anterior",
    };
  })();
  const totalDe = (desde: string, hasta: string) => {
    const filas = viajes.filter((v) => v.estatus === "vendida" && v.fecha_cierre && v.fecha_cierre.slice(0, 10) >= desde && v.fecha_cierre.slice(0, 10) <= hasta);
    return {
      vendido: filas.reduce((t, v) => t + (v.moneda === "MXN" ? v.precio_venta ?? 0 : (v.precio_venta ?? 0) * (v.tipo_cambio ?? 0)), 0),
      comision: filas.reduce((t, v) => t + ((v.moneda_comision ?? v.moneda) === "MXN" ? v.comision ?? 0 : (v.comision ?? 0) * (v.tipo_cambio_comision ?? 0)), 0),
      viajes: filas.length,
    };
  };
  // La conversión y el embudo son del MISMO periodo que las tarjetas: se piden al servidor con las fechas de la ventana.
  const { datos: porEstatus, recargar: recargarEstatus } = useDatos<Record<string, number>>(() => cargarEstatus(ventana.desde, ventana.hasta), {});
  const primeraCarga = useRef(true);
  useEffect(() => {
    if (primeraCarga.current) {
      primeraCarga.current = false;
      return;
    }
    recargarEstatus();
  }, [ventana.desde, ventana.hasta, recargarEstatus]);
  const cerradas = (porEstatus.vendida ?? 0) + (porEstatus.perdida ?? 0) + (porEstatus.cancelada ?? 0);   // la conversión es de lo CERRADO: lo abierto no cuenta hasta que se cierre
  const conversion = cerradas ? `${Math.round(((porEstatus.vendida ?? 0) / cerradas) * 100)}%` : "—";
  const ahora = totalDe(ventana.desde, ventana.hasta);
  const antes = totalDe(ventana.ad, ventana.ah);
  const cambioDe = (a: number, b: number) => (a > 0 && b > 0 ? { pct: ((a - b) / b) * 100, contra: ventana.contra } : undefined);

  const ultimos = viajes.slice(0, 8);
  const abiertas = viajes.filter((v) => v.estatus === "cotizada" && !v.opcion_oculta).length;   // un viaje con varias opciones abiertas cuenta una vez
  // La comisión de lo que todavía no sale. No se dice si está cobrada o no:
  // depende de a quién le pagó el cliente. Si depositó a la agencia, el
  // dinero ya está en la cuenta; si le pagó directo al mayorista, no. El
  // sistema no sabe cuál de las dos fue, así que da el número y ya.
  const comisionPorSalir = sumarPorMoneda(porSalir, (v) => v.comision, (v) => v.moneda_comision ?? v.moneda);

  // Las gráficas se arman con lo que ya trae la pantalla (las filas por mes de Comisiones y la lista de viajes):
  // ningún endpoint nuevo. En pesos: lo que está en pesos, tal cual, y lo demás con su estimado; sin estimado cuenta cero.
  const meses12 = Array.from({ length: 12 }, (_, i) => mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - 11 + i, 1)));
  const serieMes = meses12.map((m) => {
    const filas = comisiones.filter((c) => c.mes === m);
    return {
      mes: mes(m).split(" ")[0].slice(0, 3),
      vendido: filas.reduce((s, c) => s + (c.moneda === "MXN" ? c.vendido : c.vendido_mxn_estimado ?? 0), 0),
      comision: filas.reduce((s, c) => s + ((c.moneda_comision ?? c.moneda) === "MXN" ? c.comision : c.comision_mxn_estimado ?? 0), 0),
      viajes: filas.reduce((s, c) => s + (c.viajes || 0), 0),
    };
  });
  const mesesConVentas = serieMes.filter((p) => p.vendido > 0).length;
  const vendidas = viajes.filter((v) => v.estatus === "vendida");
  const pesos = (n: number) => dinero(n, "MXN");
  const porProveedor = Object.entries(
    vendidas.reduce<Record<string, number>>((acc, v) => {
      const nombre = (v.proveedor || "").trim();
      if (!nombre || /^sin dato$/i.test(nombre) || !v.comision || (v.moneda_comision ?? v.moneda) !== "MXN") return acc;
      acc[nombre] = (acc[nombre] ?? 0) + v.comision;
      return acc;
    }, {})
  ).map(([nombre, valor]) => ({ nombre, valor })).sort((a, b) => b.valor - a.valor).slice(0, 5);
  const porDestino = Object.entries(
    vendidas.reduce<Record<string, { n: number; gente: string[] }>>((acc, v) => {
      if (v.destino) {
        const d = (acc[v.destino] ??= { n: 0, gente: [] });
        d.n += 1;
        d.gente.push(v.cliente_nombre);
      }
      return acc;
    }, {})
  ).map(([nombre, d]) => ({ nombre, valor: d.n, gente: d.gente })).sort((a, b) => b.valor - a.valor).slice(0, 5);

  // El embudo: todo lo que se cotizó, lo que ya se cerró (de un modo o de otro) y lo que se vendió.
  const cotizadasEnTotal = Object.values(porEstatus).reduce((s, n) => s + n, 0);
  const cerradasEnTotal = cerradas;
  const embudo = [
    { etiqueta: "Cotizaciones", valor: cotizadasEnTotal },
    { etiqueta: "Ya cerradas", valor: cerradasEnTotal },
    { etiqueta: "Vendidas", valor: porEstatus.vendida ?? 0 },
  ];

  // Antigüedad de saldos, en pesos: lo que está en pesos, tal cual; lo demás al tipo de cambio de hoy, y sin tipo de cambio cuenta cero (como en las gráficas de arriba).
  const saldo = (v: PorLiquidar) => {
    const falta = Math.max((v.precio_venta || 0) - (v.abonado || 0), 0);
    return v.moneda === "MXN" ? falta : falta * (v.tipo_cambio_hoy ?? 0);
  };
  const diasPara = (iso: string) => {
    const t = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate());
    const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
    return Math.round((new Date(y, (m || 1) - 1, d || 1).getTime() - t.getTime()) / 86400000);
  };
  const saldos = { vencido: 0, semana: 0, mes: 0, despues: 0 };
  for (const v of porLiquidar) {
    const d = diasPara(v.fecha_limite_pago);
    saldos[d < 0 ? "vencido" : d <= 7 ? "semana" : d <= 30 ? "mes" : "despues"] += saldo(v);
  }
  const salidas = porSalir
    .map((v) => ({
      id: v.id, nombre: v.cliente_nombre, destino: v.destino, dias: Math.max(diasPara(v.fecha_ida), 0), fecha: fecha(v.fecha_ida),
      nota: v.comision ? dinero(v.comision, v.moneda_comision ?? v.moneda) : undefined,
    }))
    .sort((a, b) => a.dias - b.dias)
    .slice(0, 8);

  return (
    <PageTransition>
      <Franja nombre={nombre} franquicia={franquicia} periodo={nombrePeriodo} lineas={lineasDeDinero(vendidoMes)} cambio={cambioDe(ahora.vendido, antes.vendido)} cargando={cargando} />
      <Fondo>
        <div className="space-y-8">
          <div
            role="group"
            aria-label="Periodo"
            className="inline-flex rounded-md border border-gray-200 bg-white p-0.5 text-sm dark:border-gray-800 dark:bg-gray-950"
          >
            {PERIODOS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setPeriodo(p.id)}
                aria-pressed={periodo === p.id}
                className={`rounded px-3 py-1 ${
                  periodo === p.id
                    ? "bg-gray-900 text-white dark:bg-gray-50 dark:text-gray-900"
                    : "text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-50"
                }`}
              >
                {p.etiqueta}
              </button>
            ))}
            {mesesConDatos.length > 0 && (
              <Select value={otroMes} onValueChange={(m) => m && setPeriodo(`mes:${m}`)}>
                <SelectTrigger
                  aria-label="Otro mes"
                  className={`w-36 rounded border-0 bg-transparent px-3 py-1 shadow-none hover:bg-transparent ${
                    otroMes
                      ? "font-medium text-gray-900 dark:text-gray-50"
                      : "text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-50"
                  }`}
                >
                  <SelectValue placeholder="Otro mes…" />
                </SelectTrigger>
                <SelectContent align="end">
                  {mesesConDatos.map((m) => (
                    <SelectItem key={m} value={m}>
                      {mes(m)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
          {cargando && viajes.length === 0 && comisiones.length === 0 ? <EsqueletoTarjetas n={permisos.ver_comisiones ? 5 : 4} /> : null}
          <div className={`grid grid-cols-2 gap-4 ${permisos.ver_comisiones ? "xl:grid-cols-5" : "lg:grid-cols-4"} ${cargando && viajes.length === 0 && comisiones.length === 0 ? "hidden" : ""}`}>
            <Tarjeta etiqueta="Vendido" {...conEstimado(vendidoMes, sumarEstimado(delPeriodo, (c) => c.vendido_mxn_estimado), sumarEstimado(delPeriodo, (c) => c.vendido_mxn_exacto))} pie={pie} cambio={cambioDe(ahora.vendido, antes.vendido)} serie={serieMes.map((p) => p.vendido)} icono={RiMoneyDollarCircleLine} tono="slate" />
            {permisos.ver_comisiones && (
              <Tarjeta etiqueta="Comisión" {...conEstimado(comisionMes, sumarEstimado(delPeriodo, (c) => c.comision_mxn_estimado))} pie={pie} cambio={cambioDe(ahora.comision, antes.comision)} serie={serieMes.map((p) => p.comision)} icono={RiHandCoinLine} tono="esmeralda" />
            )}
            <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={`vendidos ${pie}`} cambio={cambioDe(ahora.viajes, antes.viajes)} serie={serieMes.map((p) => p.viajes)} icono={RiPlaneLine} tono="azul" />
            <Tarjeta etiqueta="Cotizaciones abiertas" valor={String(abiertas)} pie="esperando respuesta" icono={RiFileList3Line} tono="ambar" />
            <Tarjeta etiqueta="Conversión" valor={conversion} pie={cerradasEnTotal ? `${porEstatus.vendida ?? 0} de ${cerradasEnTotal} cerradas` : `${abiertas} sin cerrar`} anillo={cerradasEnTotal ? ((porEstatus.vendida ?? 0) / cerradasEnTotal) * 100 : undefined} />
          </div>

          <EtapasClientes clientes={clientes} />

          {/* Lo que hay que atender. Va arriba de todo lo demás porque es la
              razón para abrir esto un martes: "vendiste 24 mil en
              septiembre" se mira una vez al mes, "a dos les falta dinero y
              vencen el viernes" se mira a diario. */}
          {porLiquidar.length > 0 && (
            <Seccion titulo="Por liquidar" nota="saldos en pesos, por fecha límite">
              <div className="mb-4">
                <CategoryBar
                  formato={pesos}
                  vacio="No hay saldos por cobrar."
                  tramos={[
                    { etiqueta: "Vencido", valor: saldos.vencido, color: paleta.saldos.vencido },
                    { etiqueta: "Esta semana", valor: saldos.semana, color: paleta.saldos.semana },
                    { etiqueta: "Este mes", valor: saldos.mes, color: paleta.saldos.mes },
                    { etiqueta: "Después", valor: saldos.despues, color: paleta.saldos.despues },
                  ]}
                />
              </div>
              <TableRoot>
                <Table>
                  <caption className="sr-only">
                    Viajes con saldo y fecha límite de pago
                  </caption>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>Cliente</TableHeaderCell>
                      <TableHeaderCell className="hidden md:table-cell">
                        Destino
                      </TableHeaderCell>
                      <TableHeaderCell className="text-right">Saldo</TableHeaderCell>
                      <TableHeaderCell className="text-right">Vence</TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {porLiquidar.map((v) => {
                      const falta = (v.precio_venta || 0) - (v.abonado || 0);
                      const c = cuando(v.fecha_limite_pago);
                      return (
                        <TableRow key={v.id}>
                          <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                            <span className="flex items-center gap-2.5">
                              <Avatar nombre={v.cliente_nombre} />
                              {v.cliente_nombre}
                            </span>
                          </TableCell>
                          <TableCell className="hidden md:table-cell">
                            <span className="inline-flex items-center gap-1.5">
                              <PaisDestino destino={v.destino} />
                              {v.destino}
                            </span>
                          </TableCell>
                          <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                            {dinero(falta, v.moneda)}
                            <Equivalente monto={falta} moneda={v.moneda} tc={v.tipo_cambio_hoy} hoy />
                          </TableCell>
                          <TableCell className="text-right">
                            <Badge
                              variant={
                                c.vencido ? "error" : c.urgente ? "warning" : "neutral"
                              }
                            >
                              {c.texto}
                            </Badge>
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </TableRoot>
            </Seccion>
          )}

          {porSalir.length > 0 && (
            <Seccion titulo="Por salir" nota={permisos.ver_comisiones ? `${lineasDeDinero(comisionPorSalir).join(" + ")} de comisión` : undefined}>
              <LineaDeSalidas salidas={salidas} />
            </Seccion>
          )}

          <Seccion titulo="Ventas por mes" nota="últimos 12 meses, en pesos">
            {mesesConVentas >= 2 ? (
              <AreaChart
                data={serieMes}
                indice="mes"
                series={[
                  { clave: "vendido", nombre: "Vendido" },
                  { clave: "comision", nombre: "Comisión", color: paleta.hex.secundario },
                ]}
                formato={pesos}
              />
            ) : (
              <SinDatos texto={cargando ? "Cargando…" : "Cuando haya ventas en dos meses distintos, aquí se dibuja cómo van."} />
            )}
          </Seccion>

          <div className="grid gap-8 md:grid-cols-2 xl:grid-cols-3">
            <Seccion titulo="Embudo de ventas" nota={pie}>
              <Embudo pasos={embudo} />
            </Seccion>
            {permisos.ver_comisiones && (
              <Seccion titulo="Comisión por proveedor" nota="en pesos">
              {porProveedor.length > 0 ? (
                <BarList items={porProveedor} formato={pesos} />
              ) : (
                <SinDatos texto="Aún no hay ventas con proveedor y comisión." className="py-8" />
              )}
            </Seccion>
            )}
            <Seccion titulo="Destinos más vendidos">
              {porDestino.length > 0 ? (
                <ul className="space-y-3.5">
                  {porDestino.map((d) => (
                    <li key={d.nombre} className="flex items-center gap-3">
                      <PaisDestino destino={d.nombre} />
                      <span className="w-24 shrink-0 truncate text-sm font-medium text-zinc-900 dark:text-gray-50" title={d.nombre}>{d.nombre}</span>
                      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-100 dark:bg-gray-800">
                        <span className={`block h-full rounded-full ${paleta.embudo}`} style={{ width: `${(d.valor / porDestino[0].valor) * 100}%` }} />
                      </span>
                      <PilaDeAvatares nombres={d.gente} />
                      <span className="w-14 shrink-0 text-right text-xs tabular-nums text-zinc-400">{d.valor} {d.valor === 1 ? "viaje" : "viajes"}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <SinDatos texto="Aún no hay viajes vendidos." className="py-8" />
              )}
            </Seccion>
          </div>

          <Seccion
            titulo="Últimos movimientos"
            enlace={{ href: "/dashboard/viajes", texto: "Ver todos" }}
          >
            <TableRoot>
              <Table>
                <caption className="sr-only">Últimos viajes registrados</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Cliente</TableHeaderCell>
                    <TableHeaderCell>Destino</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">
                      Salida
                    </TableHeaderCell>
                    <TableHeaderCell className="text-right">Precio</TableHeaderCell>
                    <TableHeaderCell>Estatus</TableHeaderCell>
                    <TableHeaderCell className="w-24"><span className="sr-only">Acciones</span></TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {ultimos.map((v) => (
                    <TableRow key={v.id} className="group/fila">
                      <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                        <span className="flex items-center gap-2.5">
                          <Avatar nombre={v.cliente_nombre} />
                          {v.cliente_nombre}
                        </span>
                      </TableCell>
                      <TableCell>
                        <span className="inline-flex items-center gap-1.5">
                          <PaisDestino destino={v.destino} />
                          {v.destino}
                        </span>
                      </TableCell>
                      <TableCell className="hidden md:table-cell">
                        {fecha(v.fecha_ida) || "—"}
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                        {dinero(v.precio_venta, v.moneda)}
                      </TableCell>
                      <TableCell>
                        <Badge dot variant={VARIANTE[v.estatus] || "neutral"} className="rounded-full">
                          {v.estatus}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right">
                        <Link
                          href="/dashboard/viajes"
                          className="inline-flex items-center gap-1 rounded-md border border-gray-200/80 bg-white px-2 py-1 text-xs font-medium text-gray-600 opacity-0 shadow-xs transition-all duration-150 hover:border-blue-200 hover:text-blue-700 focus:opacity-100 group-hover/fila:opacity-100"
                        >
                          Abrir <RiArrowRightLine className="size-3.5" />
                        </Link>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>
            {!cargando && ultimos.length === 0 && (
              <Vacio
                texto="Todavía no hay movimientos."
                pie="Registra un viaje desde WhatsApp y aparece aquí."
              />
            )}
          </Seccion>
        </div>
      </Fondo>
    </PageTransition>
  );
}

function Seccion({
  titulo,
  nota,
  enlace,
  children,
}: {
  titulo: string;
  nota?: string;
  enlace?: { href: string; texto: string };
  children: React.ReactNode;
}) {
  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
          {titulo}
        </h2>
        {nota ? <p className="text-sm text-gray-400">{nota}</p> : null}
        {enlace ? (
          <Link
            href={enlace.href}
            className="flex items-center gap-1 text-sm text-blue-700 transition-opacity hover:opacity-70 dark:text-blue-400"
          >
            {enlace.texto} <RiArrowRightLine className="size-4" />
          </Link>
        ) : null}
      </div>
      {children}
    </section>
  );
}
