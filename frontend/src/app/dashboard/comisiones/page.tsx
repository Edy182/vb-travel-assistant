"use client";

/**
 * Lo que la agencia lleva ganado, por mes y por persona del staff.
 *
 * Solo cuenta lo vendido. Una cotización no es una comisión —todavía no
 * existe— y una cancelada dejó de serlo. Meterlas daría un número que se
 * siente bien y no se puede cobrar.
 *
 * Esto NO es "pagos": no registra abonos ni si la comisión ya se cobró.
 * Ese dato todavía no lo captura nadie.
 */

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getComisiones } from "@/lib/api";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { HistoryRowSkeleton } from "@/components/shimmer-skeleton";
import { useSesion } from "@/hooks/useSesion";
import { Caja, Encabezado, Tarjeta, Th, Vacio, dinero, mes } from "@/components/panel";

interface Fila {
  mes: string;
  staff: string;
  viajes: number;
  vendido: number;
  comision: number;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function ComisionesPage() {
  const [filas, setFilas] = useState<Fila[]>([]);
  const [cargando, setCargando] = useState(true);
  const { hayEquipo } = useSesion();

  useEffect(() => {
    getComisiones().then(setFilas).catch(console.error).finally(() => setCargando(false));
  }, []);

  // El mes en curso es el número que importa; el resto es historia.
  const mesActual = filas.length ? filas[0].mes : "";
  const delMes = filas.filter((f) => f.mes === mesActual);
  const comisionMes = delMes.reduce((s, f) => s + (f.comision || 0), 0);
  const vendidoMes = delMes.reduce((s, f) => s + (f.vendido || 0), 0);
  const viajesMes = delMes.reduce((s, f) => s + (f.viajes || 0), 0);

  return (
    <PageTransition>
      <div className="min-h-screen">
        <AnimatedGradient variant="warm" intensity="soft" />
        <Encabezado
          titulo="Comisiones"
          detalle={cargando ? "Cargando..." : "Solo cuenta lo vendido"}
        />

        <div className="p-4 md:p-8">
          {!cargando && filas.length > 0 && (
            <div className="mb-6 grid grid-cols-2 gap-3 md:max-w-2xl md:grid-cols-3">
              <Tarjeta
                etiqueta="Comisión"
                valor={dinero(comisionMes)}
                pie={mes(mesActual)}
              />
              <Tarjeta etiqueta="Vendido" valor={dinero(vendidoMes)} pie={mes(mesActual)} />
              <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={mes(mesActual)} />
            </div>
          )}

          {cargando ? (
            <Caja>
              {[0, 1, 2, 3].map((i) => (
                <HistoryRowSkeleton key={i} delay={i * 0.04} />
              ))}
            </Caja>
          ) : (
            <Caja>
              <table className="w-full">
                <caption className="sr-only">Comisiones por mes y por persona</caption>
                <thead>
                  <tr className="border-b border-black/[0.04]">
                    <Th>Mes</Th>
                    {hayEquipo && <Th>Staff</Th>}
                    <Th>Viajes</Th>
                    <Th oculta>Vendido</Th>
                    <Th>Comisión</Th>
                  </tr>
                </thead>
                <tbody>
                  {filas.map((f, i) => {
                    // Una línea por mes: sin esto, doce meses de tres
                    // personas son treinta y seis renglones iguales.
                    const nuevoMes = i === 0 || filas[i - 1].mes !== f.mes;
                    return (
                      <motion.tr
                        key={`${f.mes}-${f.staff}`}
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        transition={{ delay: Math.min(i, 20) * 0.02, ease }}
                        className={
                          nuevoMes
                            ? "border-t border-black/[0.06]"
                            : "border-b border-black/[0.03] last:border-0"
                        }
                      >
                        <td className="px-5 py-3.5">
                          {nuevoMes ? (
                            <p className="text-[13px] font-semibold text-[#555]">
                              {mes(f.mes)}
                            </p>
                          ) : null}
                        </td>
                        {hayEquipo && (
                          <td className="px-5 py-3.5">
                            <p className="text-[14px] text-[#0a0a0a]">{f.staff}</p>
                          </td>
                        )}
                        <td className="px-5 py-3.5">
                          <p className="text-[14px] tabular-nums text-[#555]">{f.viajes}</p>
                        </td>
                        <td className="hidden px-5 py-3.5 md:table-cell">
                          <p className="text-[14px] tabular-nums text-[#555]">
                            {dinero(f.vendido)}
                          </p>
                        </td>
                        <td className="px-5 py-3.5">
                          <p className="text-[14px] font-semibold tabular-nums text-[#0a0a0a]">
                            {dinero(f.comision)}
                          </p>
                        </td>
                      </motion.tr>
                    );
                  })}
                </tbody>
              </table>
              {filas.length === 0 && (
                <Vacio
                  texto="Todavía no hay viajes vendidos."
                  pie="La comisión aparece cuando un viaje pasa a vendida."
                />
              )}
            </Caja>
          )}
        </div>
      </div>
    </PageTransition>
  );
}
