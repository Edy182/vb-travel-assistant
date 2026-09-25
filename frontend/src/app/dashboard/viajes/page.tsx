"use client";

/**
 * Los viajes de la franquicia: cotizados, vendidos y cancelados.
 *
 * Se llama viajes y no ventas porque es lo único que es verdad en los tres
 * estados. Un registro cotizado no es una venta y uno cancelado dejó de
 * serlo; los tres son un viaje. El estatus ya vive en su columna.
 *
 * Todo lo que se muestra aquí lo registró alguien del staff desde su WhatsApp. El
 * panel no captura nada — si esta tabla está vacía, el problema está en la
 * conversación, no en esta pantalla.
 */

import { useState } from "react";
import { motion } from "framer-motion";
import { Search } from "lucide-react";
import { getVentas } from "@/lib/api";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { HistoryRowSkeleton } from "@/components/shimmer-skeleton";
import { useSesion } from "@/hooks/useSesion";
import { useDatos } from "@/hooks/useDatos";
import { Caja, Encabezado, Tarjeta, Th, Vacio, COLOR_ESTATUS, cuando, dinero, fecha } from "@/components/panel";

interface Viaje {
  id: number;
  folio: number | null;
  cliente_nombre: string;
  cliente_telefono: string;
  vendedor_nombre: string;
  destino: string;
  hotel: string;
  fecha_ida: string;
  fecha_vuelta: string;
  precio_venta: number | null;
  comision: number | null;
  moneda: string;
  estatus: string;
  created_at: string;
  abonado: number;
  fecha_limite_pago: string | null;
}



const ease = [0.23, 1, 0.32, 1] as const;

export default function ViajesPage() {
  const [busqueda, setBusqueda] = useState("");
  const { datos: ventas, cargando } = useDatos<Viaje[]>(getVentas, []);
  const { hayEquipo } = useSesion();
  // La columna del saldo solo aparece si hay alguna venta donde se esté
  // llevando la cuenta del dinero. Ver `seSigueElPago`.
  const haySaldos = ventas.some(seSigueElPago);

  const q = busqueda.trim().toLowerCase();
  const filtradas = q
    ? ventas.filter((v) =>
        [v.cliente_nombre, v.destino, v.hotel, v.vendedor_nombre]
          .some((campo) => (campo || "").toLowerCase().includes(q))
      )
    : ventas;

  // Se suma lo filtrado y no el total: si el dueño busca "Gisela", el número
  // de arriba tiene que ser el de Gisela o engaña.
  const vendidas = filtradas.filter((v) => v.estatus === "vendida");
  const totalVendido = vendidas.reduce((s, v) => s + (v.precio_venta || 0), 0);
  const totalComision = vendidas.reduce((s, v) => s + (v.comision || 0), 0);

  return (
    <PageTransition>
      <div className="min-h-screen">
        <AnimatedGradient variant="warm" intensity="soft" />

        <div className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6">
          <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Viajes</h1>
          <p className="mt-0.5 text-[14px] text-[#888]">
            {cargando
              ? "Cargando..."
              : `${filtradas.length} registro${filtradas.length !== 1 ? "s" : ""}`}
          </p>
        </div>

        <div className="p-4 md:p-8">
          {!cargando && vendidas.length > 0 && (
            <div className="mb-6 grid grid-cols-2 gap-3 md:max-w-md">
              <Tarjeta etiqueta="Vendido" valor={dinero(totalVendido, "MXN")} />
              <Tarjeta etiqueta="Comisión" valor={dinero(totalComision, "MXN")} />
            </div>
          )}

          <div className="relative mb-6">
            <Search
              className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#bbb]"
              strokeWidth={1.5}
            />
            <input
              type="text"
              placeholder={hayEquipo ? "Buscar por cliente, destino, hotel o staff..." : "Buscar por cliente, destino u hotel..."}
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              className="h-10 w-full rounded-xl border border-white/60 bg-white/60 pl-10 pr-4 text-[14px] text-[#0a0a0a] placeholder-[#aaa] outline-none backdrop-blur-xl transition-all duration-200 focus:border-[#635bff]/30 focus:ring-2 focus:ring-[#635bff]/10"
              style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.02)" }}
            />
          </div>

          {cargando && (
            <div
              role="status"
              aria-label="Cargando viajes"
              aria-busy="true"
              className="overflow-hidden rounded-lg border border-[#e5e7eb] bg-white"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {[0, 1, 2, 3, 4].map((i) => (
                <HistoryRowSkeleton key={i} delay={i * 0.04} />
              ))}
            </div>
          )}

          {!cargando && (
            <div
              className="overflow-hidden rounded-lg border border-[#e5e7eb] bg-white"
              style={{
                boxShadow:
                  "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)",
              }}
            >
              <table className="w-full">
                <caption className="sr-only">Viajes registrados de la franquicia</caption>
                <thead>
                  <tr className="border-b border-black/[0.04]">
                    <Th>Cliente</Th>
                    <Th>Destino</Th>
                    <Th oculta>Fechas</Th>
                    <Th>Precio</Th>
                    <Th oculta>Comisión</Th>
                    {haySaldos && <Th>Saldo</Th>}
                    {hayEquipo && <Th oculta>Staff</Th>}
                    <Th>Estatus</Th>
                  </tr>
                </thead>
                <tbody>
                  {filtradas.map((v, i) => (
                    <motion.tr
                      key={v.id}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: Math.min(i, 20) * 0.02, ease }}
                      className="border-b border-black/[0.03] last:border-0"
                    >
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] font-semibold text-[#0a0a0a]">
                          {v.cliente_nombre}
                        </p>
                        {v.folio ? (
                          <p className="text-[11px] text-[#bbb]">#{v.folio}</p>
                        ) : null}
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] text-[#555]">{v.destino}</p>
                        {v.hotel ? (
                          <p className="text-[12px] text-[#aaa]">{v.hotel}</p>
                        ) : null}
                      </td>
                      <td className="hidden px-5 py-3.5 md:table-cell">
                        <p className="text-[13px] text-[#999]">
                          {fecha(v.fecha_ida)}
                          {v.fecha_vuelta ? ` – ${fecha(v.fecha_vuelta)}` : ""}
                        </p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] tabular-nums text-[#0a0a0a]">
                          {dinero(v.precio_venta, v.moneda)}
                        </p>
                      </td>
                      <td className="hidden px-5 py-3.5 md:table-cell">
                        <p className="text-[14px] tabular-nums text-[#555]">
                          {dinero(v.comision, v.moneda)}
                        </p>
                      </td>
                      {haySaldos && (
                        <td className="px-5 py-3.5">
                          {seSigueElPago(v) ? (
                            <Saldo venta={v} />
                          ) : (
                            <p className="text-[14px] text-[#ddd]">—</p>
                          )}
                        </td>
                      )}
                      {hayEquipo && (
                        <td className="hidden px-5 py-3.5 md:table-cell">
                          <p className="text-[13px] text-[#999]">
                            {v.vendedor_nombre || "—"}
                          </p>
                        </td>
                      )}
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
                    </motion.tr>
                  ))}
                </tbody>
              </table>

              {filtradas.length === 0 && (
                <div className="py-16 text-center">
                  <p className="text-[14px] text-[#999]">
                    {ventas.length === 0
                      ? "Todavía no hay viajes registrados."
                      : "Sin resultados"}
                  </p>
                  {ventas.length === 0 && (
                    <p className="mt-1 text-[13px] text-[#bbb]">
                      Se registran desde WhatsApp y aparecen aquí solas.
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </PageTransition>
  );
}



/**
 * Si de esta venta se está llevando la cuenta del dinero.
 *
 * Hace falta que alguien haya empezado: un abono registrado o una fecha
 * límite puesta. Sin ninguno de los dos, que no haya pagos NO significa que
 * el cliente deba — significa que nadie lo apuntó. La venta de agosto que
 * ya viajó salía debiendo el precio completo, que es una deuda inventada.
 */
function seSigueElPago(v: Viaje) {
  if (v.estatus !== "vendida" || !v.precio_venta) return false;
  return (v.abonado || 0) > 0 || Boolean(v.fecha_limite_pago);
}

/**
 * El saldo del cliente y qué tan urgente es cobrarlo.
 *
 * El color sale de la fecha límite y no del monto: deber 2,000 que vencen
 * mañana es más urgente que deber 40,000 que vencen en tres meses.
 */
function Saldo({ venta }: { venta: Viaje }) {
  const falta = (venta.precio_venta || 0) - (venta.abonado || 0);
  if (falta <= 0) {
    return <p className="text-[13px] font-medium text-emerald-600">pagado</p>;
  }
  const c = cuando(venta.fecha_limite_pago);
  return (
    <div>
      <p className="text-[14px] tabular-nums text-[#0a0a0a]">
        {dinero(falta, venta.moneda)}
      </p>
      {c.texto ? (
        <p
          className={cn(
            "text-[11px]",
            c.vencido ? "text-red-600" : c.urgente ? "text-amber-600" : "text-[#bbb]"
          )}
        >
          {c.texto}
        </p>
      ) : null}
    </div>
  );
}
