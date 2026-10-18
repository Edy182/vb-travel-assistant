"use client";

/**
 * Conversión y por qué se caen las ventas.
 *
 * De cada diez viajes cotizados, cuántos se cerraron. Es la pregunta que un
 * dueño de agencia hace y que hasta ahora no podía contestar con nada.
 *
 * Los motivos salen de `motivo_cancelacion`, que existe justamente para
 * esto: en prosa libre cada quien lo escribe distinto y no hay nada que
 * agrupar.
 *
 * Lo cancelado por error de captura no cuenta en ningún número de aquí. Un
 * duplicado no es un cliente que se perdió —nunca fue una oportunidad— y
 * meterlo en la división hace que los dedazos se vean como ventas caídas.
 */

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { getComisiones, getReportes, getVentas } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { paleta } from "@/lib/paleta";
import { useSesion } from "@/hooks/useSesion";
import { dinero, lineasConEstimado, mes, montosDe } from "@/components/panel";
import { comisionPorProveedor, embudoDe, mesDe, serieMensual, type FilaComision, type ViajeConProveedor } from "@/lib/analisis";
import { PageTransition } from "@/components/page-transition";

// La barra carga aparte (comparte módulo con `recharts`): la pantalla abre con sus números y la barra llega después.
const CategoryBar = dynamic(() => import("@/components/tremor/charts").then((m) => m.CategoryBar), { ssr: false, loading: () => <div className="h-14 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" /> });
const carga = () => <div className="h-56 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" />;
const AreaChart = dynamic(() => import("@/components/tremor/charts").then((m) => m.AreaChart), { ssr: false, loading: carga });
const BarList = dynamic(() => import("@/components/tremor/charts").then((m) => m.BarList), { ssr: false, loading: carga });
const Embudo = dynamic(() => import("@/components/tremor/charts").then((m) => m.Embudo), { ssr: false, loading: carga });
import { Encabezado, Fondo, SinDatos, Tarjeta, Vacio, SinPermiso } from "@/components/tremor/shell";
import { CajaV0 } from "@/components/inicio";
import { FilaDeCifras } from "@/components/fila-de-cifras";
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

interface PorEstatus { estatus: string; n: number; monto_por_moneda: Record<string, number>; monto_mxn_estimado: number | null }
interface Motivo { motivo: string; n: number }
interface PorMes { mes: string; vendidas: number; cotizadas: number; perdidas: number; canceladas: number }

interface Reportes {
  por_estatus: PorEstatus[];
  motivos: Motivo[];
  por_mes: PorMes[];
  errores_captura: number;
}

const VACIO: Reportes = {
  por_estatus: [], motivos: [], por_mes: [], errores_captura: 0,
};

/** Lo que las gráficas de ventas por mes y de comisión por proveedor leen: los viajes y las filas por mes de Comisiones (los mismos de otras pantallas, ningún endpoint nuevo). Un fallo deja la gráfica sin datos, no la pantalla. */
async function cargarGraficas(): Promise<{ viajes: ViajeConProveedor[]; comisiones: FilaComision[] }> {
  const [v, c] = await Promise.allSettled([getVentas(), getComisiones()]);
  return { viajes: v.status === "fulfilled" ? v.value ?? [] : [], comisiones: c.status === "fulfilled" ? c.value ?? [] : [] };
}

function porcentaje(parte: number, total: number) {
  if (!total) return "—";
  return `${Math.round((parte / total) * 100)}%`;
}

const TODO = "__todo__";

// Los periodos que un dueño de agencia realmente mira. No un calendario de
// rango libre: elegir dos fechas para ver "los últimos tres meses" es más
// trabajo que el que ahorra.
const PERIODOS = [
  { valor: "3", etiqueta: "Últimos 3 meses" },
  { valor: "6", etiqueta: "Últimos 6 meses" },
  { valor: "12", etiqueta: "Últimos 12 meses" },
  { valor: TODO, etiqueta: "Todo" },
];

export default function ReportesPage() {
  const { permisos } = useSesion();
  const [periodo, setPeriodo] = useState("12");
  const { datos, cargando, recargar } = useDatos<Reportes>(
    () => getReportes({ meses: periodo === TODO ? undefined : Number(periodo) }).then((d) => ({ ...VACIO, ...d })),
    VACIO
  );

  // El periodo vale para TODA la pantalla (tarjetas, barra, meses y motivos): el servidor corta cada número
  // a los últimos N meses del calendario. Al cambiarlo se vuelve a pedir; mientras llega se queda lo anterior.
  const primera = useRef(true);
  useEffect(() => {
    if (primera.current) {
      primera.current = false;
      return;
    }
    recargar();
  }, [periodo, recargar]);
  const { datos: graficas } = useDatos(cargarGraficas, { viajes: [] as ViajeConProveedor[], comisiones: [] as FilaComision[] });
  const porMes = datos.por_mes;
  const etiquetaPeriodo = PERIODOS.find((p) => p.valor === periodo)?.etiqueta ?? "";

  const cuenta = (e: string) =>
    datos.por_estatus.find((x) => x.estatus === e)?.n ?? 0;
  const vendidas = cuenta("vendida");
  const cotizadas = cuenta("cotizada");
  const perdidas = cuenta("perdida");
  const canceladas = cuenta("cancelada");
  const total = vendidas + cotizadas + perdidas + canceladas;

  // La conversión es de lo CERRADO: vendido entre vendido más perdido o cancelado. Una cotización perdida
  // también fue una oportunidad y resta; lo que sigue abierto no cuenta hasta que se cierre.
  const conversion = porcentaje(vendidas, vendidas + perdidas + canceladas);
  // Las gráficas siguen el periodo de la pantalla: los últimos N meses («Todo» muestra los últimos 12).
  const mesesElegidos = periodo === TODO ? 12 : Number(periodo);
  const hoy = new Date();
  const serieMes = serieMensual(graficas.comisiones, mesesElegidos, hoy);
  const mesesConVentas = serieMes.filter((p) => p.vendido > 0).length;
  const porProveedor = comisionPorProveedor(graficas.viajes, periodo === TODO ? null : `${mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - (mesesElegidos - 1), 1))}-01`);
  const embudo = embudoDe(Object.fromEntries(datos.por_estatus.map((x) => [x.estatus, x.n])));
  const pesos = (n: number) => dinero(n, "MXN");
  const filaVendida = datos.por_estatus.find((x) => x.estatus === "vendida");
  const vendido = lineasConEstimado(montosDe(filaVendida?.monto_por_moneda), filaVendida?.monto_mxn_estimado);

  if (!permisos.ver_todo) return <SinPermiso titulo="Reportes" />;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          eyebrow="Gestión"
          titulo="Reportes"
          detalle={
            cargando ? "Cargando…" : `${total} viaje${total !== 1 ? "s" : ""} · ${etiquetaPeriodo.toLowerCase()}`
          }
          derecha={
            <Select value={periodo} onValueChange={setPeriodo}>
              <SelectTrigger aria-label="Periodo" className="w-44 py-1.5">
                <SelectValue />
              </SelectTrigger>
              <SelectContent align="end">
                {PERIODOS.map((p) => (
                  <SelectItem key={p.valor} value={p.valor}>
                    {p.etiqueta}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          }
        />

        <div className="space-y-5">

          {!cargando && total === 0 && (
            <div>
              <Vacio
                texto={periodo === TODO ? "Todavía no hay nada que reportar." : "No hay operaciones en este periodo."}
                pie={periodo === TODO ? "Los números aparecen cuando se registren viajes desde WhatsApp." : "Elige otro periodo para ver más."}
              />
            </div>
          )}

          {!cargando && total > 0 && (
            <>
              <FilaDeCifras className="md:grid-cols-3">
                <Tarjeta
                  etiqueta="Conversión"
                  valor={conversion}
                  pie="de lo que ya se cerró"
                  maestro
                />
                <Tarjeta etiqueta="Vendido" valor={vendido} pie={`${vendidas} venta${vendidas !== 1 ? "s" : ""}`} />
                <Tarjeta etiqueta="Abiertas" valor={String(cotizadas)} pie="sin cerrar" />
              </FilaDeCifras>

              <CajaV0 titulo="Cómo se reparten tus operaciones">
                <CategoryBar
                  tramos={[
                    { etiqueta: "Vendidas", valor: vendidas, color: paleta.tramos.vendidas },
                    { etiqueta: "Abiertas", valor: cotizadas, color: paleta.tramos.abiertas },
                    { etiqueta: "Perdidas", valor: perdidas, color: paleta.tramos.perdidas },
                    { etiqueta: "Canceladas", valor: canceladas, color: paleta.tramos.canceladas },
                  ]}
                />
              </CajaV0>

              <CajaV0 titulo="Ventas por mes" className="shadow-none">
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
                  <SinDatos texto="Cuando haya ventas en dos meses distintos, aquí se dibuja cómo van." />
                )}
              </CajaV0>

              <div className="grid gap-5 xl:grid-cols-2">
                <CajaV0 titulo="Embudo de ventas" className="shadow-none">
                  <Embudo pasos={embudo} />
                </CajaV0>
                {permisos.ver_comisiones && (
                  <CajaV0 titulo="Comisión por proveedor" className="shadow-none">
                    {porProveedor.length > 0 ? <BarList items={porProveedor} formato={pesos} /> : <SinDatos texto="Aún no hay ventas con proveedor y comisión." className="py-8" />}
                  </CajaV0>
                )}
              </div>

              <CajaV0 titulo="Por mes" sinRelleno>
                {/* En el celular: una tarjeta por mes con sus cuatro cuentas y la conversión; la tabla de seis columnas no cabe. */}
                <ul className="divide-y divide-slate-100 border-t border-slate-100 md:hidden">
                  {porMes.map((m) => {
                    const cerradasMes = m.vendidas + m.perdidas + m.canceladas;
                    return (
                      <li key={m.mes} className="px-4 py-3">
                        <div className="flex items-baseline justify-between">
                          <p className="text-sm font-medium text-slate-950">{mes(m.mes)}</p>
                          <p className="text-xs tabular-nums text-slate-500">Conversión {porcentaje(m.vendidas, cerradasMes)}</p>
                        </div>
                        <p className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs tabular-nums">
                          <span className="text-emerald-700">{m.vendidas} vendidas</span>
                          <span className="text-amber-700">{m.cotizadas} abiertas</span>
                          <span className="text-red-700">{m.perdidas} perdidas</span>
                          <span className="text-red-700">{m.canceladas} canceladas</span>
                        </p>
                      </li>
                    );
                  })}
                </ul>
                <div className="max-md:hidden">
                  <TableRoot className="rounded-none border-0 border-t shadow-none">
                    <Table>
                      <caption className="sr-only">Viajes por mes y estatus</caption>
                      <TableHead>
                        <TableRow>
                          <TableHeaderCell>Mes</TableHeaderCell>
                          <TableHeaderCell className="text-right">Vendidas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Abiertas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Perdidas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Canceladas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Conversión</TableHeaderCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {porMes.map((m) => {
                          const cerradas = m.vendidas + m.perdidas + m.canceladas;   // la conversión de un mes es de lo cerrado
                          return (
                            <TableRow key={m.mes}>
                              <TableCell className="text-gray-900 dark:text-gray-50">
                                {mes(m.mes)}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-emerald-700 dark:text-emerald-500">
                                {m.vendidas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-amber-700 dark:text-amber-500">
                                {m.cotizadas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-red-700 dark:text-red-500">
                                {m.perdidas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-red-700 dark:text-red-500">
                                {m.canceladas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums">
                                {porcentaje(m.vendidas, cerradas)}
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </TableRoot>
                </div>
              </CajaV0>

              <CajaV0 titulo="Motivo de pérdida o cancelación" sinRelleno>
                <div>
                  {datos.motivos.length === 0 ? (
                    <Vacio texto="Nada perdido ni cancelado todavía." />
                  ) : (
                    <TableRoot className="rounded-none border-0 border-t shadow-none">
                      <Table>
                        <caption className="sr-only">Motivos de pérdida o cancelación</caption>
                        <TableHead>
                          <TableRow>
                            <TableHeaderCell>Motivo</TableHeaderCell>
                            <TableHeaderCell className="text-right">Viajes</TableHeaderCell>
                            <TableHeaderCell className="hidden text-right md:table-cell">
                              Del total perdido o cancelado
                            </TableHeaderCell>
                          </TableRow>
                        </TableHead>
                        <TableBody>
                          {datos.motivos.map((m) => (
                            <TableRow key={m.motivo}>
                              <TableCell className="text-gray-900 dark:text-gray-50">
                                {m.motivo}
                              </TableCell>
                              <TableCell className="text-right tabular-nums">{m.n}</TableCell>
                              <TableCell className="hidden text-right tabular-nums text-gray-500 md:table-cell">
                                {porcentaje(m.n, perdidas + canceladas)}
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    </TableRoot>
                  )}
                </div>
                {datos.errores_captura > 0 && (
                  <p className="p-4 text-xs text-slate-500">
                    {datos.errores_captura} registro
                    {datos.errores_captura !== 1 ? "s" : ""} se cancel
                    {datos.errores_captura !== 1 ? "aron" : "ó"} por error de captura y
                    no cuenta{datos.errores_captura !== 1 ? "n" : ""} en estos números.
                  </p>
                )}
              </CajaV0>
            </>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
