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
import {
} from "@remixicon/react";
import { RiArrowRightLine } from "@remixicon/react";
import { getReportes, getComisiones, getVentas, getProximos } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { cuando, dinero, Equivalente, fecha, lineasConEstimado, lineasDeDinero, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Badge } from "@/components/tremor/Badge";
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
  const total = n("vendida") + n("cotizada") + n("cancelada");
  return {
    viajes: v,
    comisiones: c,
    conversion: total ? `${Math.round((n("vendida") / total) * 100)}%` : "—",
    porLiquidar: p?.por_liquidar ?? [],
    porSalir: p?.por_salir ?? [],
  };
}

export default function ResumenPage() {
  const { datos, cargando } = useDatos(cargarResumen, VACIO);
  const { viajes, comisiones, conversion, porLiquidar, porSalir } = datos;

  const mesActual = comisiones.length ? comisiones[0].mes : "";
  const delMes = comisiones.filter((c) => c.mes === mesActual);
  const comisionMes = sumarPorMoneda(delMes, (c) => c.comision, (c) => c.moneda_comision);
  const vendidoMes = sumarPorMoneda(delMes, (c) => c.vendido, (c) => c.moneda);
  const viajesMes = delMes.reduce((s, c) => s + (c.viajes || 0), 0);
  // «Este mes» solo si el mes que se muestra (el último que tiene ventas) es el
  // de calendario; si no, se dice cuál es ("sep 2026").
  const hoy = new Date();
  const delCalendario = `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, "0")}`;
  const esteMes = mesActual === delCalendario;
  const nombreMes = esteMes ? "este mes" : mes(mesActual);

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
          detalle={cargando ? "Cargando…" : mes(mesActual) || "Sin movimientos todavía"}
        />

        <div className="mt-6 space-y-8 lg:mt-10">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Tarjeta etiqueta="Vendido" valor={lineasConEstimado(vendidoMes, sumarEstimado(delMes, (c) => c.vendido_mxn_estimado))} pie={nombreMes} />
            <Tarjeta etiqueta="Comisión" valor={lineasConEstimado(comisionMes, sumarEstimado(delMes, (c) => c.comision_mxn_estimado))} pie={nombreMes} />
            <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={esteMes ? "vendidos este mes" : `vendidos en ${nombreMes}`} />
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
                            <Equivalente monto={falta} moneda={v.moneda} tc={v.tipo_cambio} />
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
