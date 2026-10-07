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

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
} from "@remixicon/react";
import { RiArrowRightLine } from "@remixicon/react";
import { getReportes, getComisiones, getVentas, getProximos } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { conEstimado, cuando, dinero, Equivalente, fecha, lineasDeDinero, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Badge } from "@/components/tremor/Badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/tremor/Select";
import { Encabezado, Fondo, Tarjeta, Vacio } from "@/components/tremor/shell";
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
  viajes: Viaje[];
  comisiones: Comision[];
  conversion: string;
  porLiquidar: PorLiquidar[];
  porSalir: PorSalir[];
}

const VACIO: Resumen = {
  viajes: [], comisiones: [], conversion: "—", porLiquidar: [], porSalir: [],
};

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  perdida: "error",
  cancelada: "error",
};

/** Las cuatro llamadas que arma esta pantalla, en una sola promesa. */
async function cargarResumen(): Promise<Resumen> {
  const [v, c, r, p] = await Promise.all([
    getVentas(), getComisiones(), getReportes(), getProximos(),
  ]);
  const porEstatus = r?.por_estatus ?? [];
  const n = (e: string) =>
    porEstatus.find((x: { estatus: string }) => x.estatus === e)?.n ?? 0;
  // La conversión es de lo CERRADO (vendido, perdido o cancelado): lo que sigue abierto no cuenta hasta que se cierre.
  const cerradas = n("vendida") + n("perdida") + n("cancelada");
  return {
    viajes: v,
    comisiones: c,
    conversion: cerradas ? `${Math.round((n("vendida") / cerradas) * 100)}%` : "—",
    porLiquidar: p?.por_liquidar ?? [],
    porSalir: p?.por_salir ?? [],
  };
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
  const { restringido } = useSesion();
  const router = useRouter();
  // El staff no ve el resumen de la franquicia: lo que le toca son sus viajes.
  useEffect(() => {
    if (restringido) router.replace("/dashboard/viajes");
  }, [restringido, router]);
  const { datos, cargando } = useDatos(cargarResumen, VACIO);
  const { viajes, comisiones, conversion, porLiquidar, porSalir } = datos;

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

  const ultimos = viajes.slice(0, 8);
  const abiertas = viajes.filter((v) => v.estatus === "cotizada").length;
  // La comisión de lo que todavía no sale. No se dice si está cobrada o no:
  // depende de a quién le pagó el cliente. Si depositó a la agencia, el
  // dinero ya está en la cuenta; si le pagó directo al mayorista, no. El
  // sistema no sabe cuál de las dos fue, así que da el número y ya.
  const comisionPorSalir = sumarPorMoneda(porSalir, (v) => v.comision, (v) => v.moneda_comision ?? v.moneda);

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Resumen"
          detalle={cargando ? "Cargando…" : nombrePeriodo}
        />

        <div className="mt-6 space-y-8 lg:mt-10">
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
                  className={`w-36 rounded border-0 px-3 py-1 shadow-none ${
                    otroMes
                      ? "bg-gray-900 text-white hover:bg-gray-900 dark:bg-gray-50 dark:text-gray-900"
                      : "bg-transparent text-gray-600 hover:bg-transparent hover:text-gray-900 dark:text-gray-400 dark:hover:text-gray-50"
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
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Tarjeta etiqueta="Vendido" {...conEstimado(vendidoMes, sumarEstimado(delPeriodo, (c) => c.vendido_mxn_estimado), sumarEstimado(delPeriodo, (c) => c.vendido_mxn_exacto))} pie={pie} />
            <Tarjeta etiqueta="Comisión" {...conEstimado(comisionMes, sumarEstimado(delPeriodo, (c) => c.comision_mxn_estimado))} pie={pie} />
            <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={`vendidos ${pie}`} />
            <Tarjeta etiqueta="Conversión" valor={conversion} pie={`${abiertas} sin cerrar`} />
          </div>

          {/* Lo que hay que atender. Va arriba de todo lo demás porque es la
              razón para abrir esto un martes: "vendiste 24 mil en
              septiembre" se mira una vez al mes, "a dos les falta dinero y
              vencen el viernes" se mira a diario. */}
          {porLiquidar.length > 0 && (
            <Seccion titulo="Por liquidar">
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
                            {v.cliente_nombre}
                          </TableCell>
                          <TableCell className="hidden md:table-cell">
                            {v.destino}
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
            <Seccion titulo="Por salir" nota={`${lineasDeDinero(comisionPorSalir).join(" + ")} de comisión`}>
              <TableRoot>
                <Table>
                  <caption className="sr-only">
                    Viajes vendidos que todavía no salen
                  </caption>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>Cliente</TableHeaderCell>
                      <TableHeaderCell className="hidden md:table-cell">
                        Destino
                      </TableHeaderCell>
                      <TableHeaderCell className="hidden text-right md:table-cell">
                        Comisión
                      </TableHeaderCell>
                      <TableHeaderCell className="text-right">Sale</TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {porSalir.slice(0, 8).map((v) => (
                      <TableRow key={v.id}>
                        <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                          {v.cliente_nombre}
                        </TableCell>
                        <TableCell className="hidden md:table-cell">{v.destino}</TableCell>
                        <TableCell className="hidden text-right tabular-nums md:table-cell">
                          {dinero(v.comision, v.moneda_comision ?? v.moneda)}
                        </TableCell>
                        <TableCell className="text-right text-gray-500">
                          {fecha(v.fecha_ida)}{" "}
                          <span className="text-gray-400">
                            · {cuando(v.fecha_ida).texto}
                          </span>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableRoot>
            </Seccion>
          )}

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
                  </TableRow>
                </TableHead>
                <TableBody>
                  {ultimos.map((v) => (
                    <TableRow key={v.id}>
                      <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                        {v.cliente_nombre}
                      </TableCell>
                      <TableCell>{v.destino}</TableCell>
                      <TableCell className="hidden md:table-cell">
                        {fecha(v.fecha_ida) || "—"}
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                        {dinero(v.precio_venta, v.moneda)}
                      </TableCell>
                      <TableCell>
                        <Badge variant={VARIANTE[v.estatus] || "neutral"}>
                          {v.estatus}
                        </Badge>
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
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-50">
          {titulo}
        </h2>
        {nota ? <p className="text-sm text-gray-400">{nota}</p> : null}
        {enlace ? (
          <Link
            href={enlace.href}
            className="flex items-center gap-1 text-sm text-rose-600 transition-opacity hover:opacity-70 dark:text-rose-500"
          >
            {enlace.texto} <RiArrowRightLine className="size-4" />
          </Link>
        ) : null}
      </div>
      {children}
    </section>
  );
}
