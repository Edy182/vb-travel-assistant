"use client";

/**
 * La portada del panel: el mes de la franquicia en una pantalla.
 *
 * Es lo primero que ve el dueño al entrar, y por eso no es una bandeja ni
 * una tabla larga: son cuatro números y los últimos movimientos. Todo lo
 * demás está a un clic.
 *
 * No tiene endpoint propio a propósito. Se arma con las mismas llamadas que
 * alimentan Viajes, Comisiones y Reportes: una consulta más en el servidor
 * para repetir lo que ya se sabe calcular es deuda desde el primer día.
 */

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { getReportes, getComisiones, getVentas, getProximos } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { Caja, Encabezado, Tarjeta, Th, Vacio, COLOR_ESTATUS, cuando, dinero, fecha, mes } from "@/components/panel";
import { cn } from "@/lib/utils";

interface Viaje {
  id: number;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
  precio_venta: number | null;
  moneda: string;
  estatus: string;
  vendedor_nombre: string;
}

interface PorLiquidar {
  id: number;
  folio: number | null;
  cliente_nombre: string;
  destino: string;
  precio_venta: number | null;
  moneda: string;
  fecha_limite_pago: string;
  abonado: number;
}

interface PorSalir {
  id: number;
  folio: number | null;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
  precio_venta: number | null;
  comision: number | null;
  moneda: string;
}

interface Comision {
  mes: string;
  staff: string;
  viajes: number;
  vendido: number;
  comision: number;
}

interface Resumen {
  viajes: Viaje[];
  comisiones: Comision[];
  conversion: string;
  porLiquidar: PorLiquidar[];
  porSalir: PorSalir[];
}

const RESUMEN_VACIO: Resumen = {
  viajes: [], comisiones: [], conversion: "—", porLiquidar: [], porSalir: [],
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
  const { datos, cargando } = useDatos(cargarResumen, RESUMEN_VACIO);
  const { viajes, comisiones, conversion, porLiquidar, porSalir } = datos;

  const mesActual = comisiones.length ? comisiones[0].mes : "";
  const delMes = comisiones.filter((c) => c.mes === mesActual);
  const comisionMes = delMes.reduce((s, c) => s + (c.comision || 0), 0);
  const vendidoMes = delMes.reduce((s, c) => s + (c.vendido || 0), 0);
  const viajesMes = delMes.reduce((s, c) => s + (c.viajes || 0), 0);

  const ultimos = viajes.slice(0, 8);
  // La comisión de lo que todavía no sale. No se dice si está cobrada o no,
  // porque depende de a quién le pagó el cliente: si depositó a la agencia,
  // el dinero ya está en la cuenta; si le pagó directo al mayorista, no. El
  // sistema no sabe cuál de las dos fue, así que da el número y ya.
  const comisionPorSalir = porSalir.reduce((s, v) => s + (v.comision || 0), 0);
  const abiertas = viajes.filter((v) => v.estatus === "cotizada").length;

  return (
    <PageTransition>
      <div className="min-h-screen">
        <AnimatedGradient variant="warm" intensity="soft" />
        <Encabezado
          titulo="Resumen"
          detalle={cargando ? "Cargando..." : mes(mesActual) || "Sin movimientos todavía"}
        />

        <div className="space-y-8 p-4 md:p-8">
          <div className="grid grid-cols-2 gap-3 md:max-w-3xl md:grid-cols-4">
            <Tarjeta etiqueta="Vendido" valor={dinero(vendidoMes)} pie="este mes" />
            <Tarjeta etiqueta="Comisión" valor={dinero(comisionMes)} pie="este mes" />
            <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie="vendidos este mes" />
            <Tarjeta etiqueta="Conversión" valor={conversion} pie={`${abiertas} sin cerrar`} />
          </div>

          {/* Lo que hay que atender. Va arriba de todo lo demás porque es la
              razón para abrir esto un martes: "vendiste 24 mil en
              septiembre" se mira una vez al mes, "a dos les falta dinero y
              vencen el viernes" se mira a diario. */}
          {porLiquidar.length > 0 && (
            <section>
              <h2 className="mb-3 text-[13px] font-semibold text-[#555]">Por liquidar</h2>
              <Caja>
                <table className="w-full">
                  <caption className="sr-only">Viajes con saldo y fecha límite de pago</caption>
                  <thead>
                    <tr className="border-b border-black/[0.04]">
                      <Th>Cliente</Th>
                      <Th oculta>Destino</Th>
                      <Th>Falta</Th>
                      <Th>Vence</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {porLiquidar.map((v) => {
                      const falta = (v.precio_venta || 0) - (v.abonado || 0);
                      const c = cuando(v.fecha_limite_pago);
                      return (
                        <tr key={v.id} className="border-b border-black/[0.03] last:border-0">
                          <td className="px-5 py-3.5">
                            <p className="text-[14px] font-semibold text-[#0a0a0a]">
                              {v.cliente_nombre}
                            </p>
                          </td>
                          <td className="hidden px-5 py-3.5 md:table-cell">
                            <p className="text-[14px] text-[#555]">{v.destino}</p>
                          </td>
                          <td className="px-5 py-3.5">
                            <p className="text-[14px] tabular-nums text-[#0a0a0a]">
                              {dinero(falta, v.moneda)}
                            </p>
                          </td>
                          <td className="px-5 py-3.5">
                            <span
                              className={cn(
                                "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                                c.vencido
                                  ? "bg-red-500/10 text-red-600"
                                  : c.urgente
                                    ? "bg-amber-500/10 text-amber-600"
                                    : "bg-gray-100 text-gray-500"
                              )}
                            >
                              {c.texto}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </Caja>
            </section>
          )}

          {porSalir.length > 0 && (
            <section>
              <div className="mb-3 flex items-baseline justify-between">
                <h2 className="text-[13px] font-semibold text-[#555]">Por salir</h2>
                <p className="text-[12px] text-[#aaa]">
                  {dinero(comisionPorSalir)} de comisión
                </p>
              </div>
              <Caja>
                <table className="w-full">
                  <caption className="sr-only">Viajes vendidos que todavía no salen</caption>
                  <thead>
                    <tr className="border-b border-black/[0.04]">
                      <Th>Cliente</Th>
                      <Th oculta>Destino</Th>
                      <Th oculta>Comisión</Th>
                      <Th>Sale</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {porSalir.slice(0, 8).map((v) => (
                      <tr key={v.id} className="border-b border-black/[0.03] last:border-0">
                        <td className="px-5 py-3.5">
                          <p className="text-[14px] font-semibold text-[#0a0a0a]">
                            {v.cliente_nombre}
                          </p>
                        </td>
                        <td className="hidden px-5 py-3.5 md:table-cell">
                          <p className="text-[14px] text-[#555]">{v.destino}</p>
                        </td>
                        <td className="hidden px-5 py-3.5 md:table-cell">
                          <p className="text-[14px] tabular-nums text-[#555]">
                            {dinero(v.comision, v.moneda)}
                          </p>
                        </td>
                        <td className="px-5 py-3.5">
                          <p className="text-[13px] text-[#999]">
                            {fecha(v.fecha_ida)}{" "}
                            <span className="text-[#ccc]">· {cuando(v.fecha_ida).texto}</span>
                          </p>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Caja>
            </section>
          )}

          <section>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[13px] font-semibold text-[#555]">Últimos movimientos</h2>
              <Link
                href="/dashboard/viajes"
                className="flex items-center gap-1 text-[13px] text-[#635bff] transition-opacity hover:opacity-70"
              >
                Ver todos <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
            <Caja>
              <table className="w-full">
                <caption className="sr-only">Últimos viajes registrados</caption>
                <thead>
                  <tr className="border-b border-black/[0.04]">
                    <Th>Cliente</Th>
                    <Th>Destino</Th>
                    <Th oculta>Salida</Th>
                    <Th>Precio</Th>
                    <Th>Estatus</Th>
                  </tr>
                </thead>
                <tbody>
                  {ultimos.map((v) => (
                    <tr key={v.id} className="border-b border-black/[0.03] last:border-0">
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] font-semibold text-[#0a0a0a]">
                          {v.cliente_nombre}
                        </p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] text-[#555]">{v.destino}</p>
                      </td>
                      <td className="hidden px-5 py-3.5 md:table-cell">
                        <p className="text-[13px] text-[#999]">{fecha(v.fecha_ida) || "—"}</p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] tabular-nums text-[#0a0a0a]">
                          {dinero(v.precio_venta, v.moneda)}
                        </p>
                      </td>
                      <td className="px-5 py-3.5">
                        <span
                          className={cn(
                            "rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                            COLOR_ESTATUS[v.estatus] || "bg-gray-100 text-gray-500"
                          )}
                        >
                          {v.estatus}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!cargando && ultimos.length === 0 && (
                <Vacio
                  texto="Todavía no hay movimientos."
                  pie="Registra un viaje desde WhatsApp y aparece aquí."
                />
              )}
            </Caja>
          </section>
        </div>
      </div>
    </PageTransition>
  );
}
