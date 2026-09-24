"use client";

/**
 * Los clientes de la franquicia.
 *
 * Ordenados por su último viaje y no por nombre: a quien acaba de viajar es
 * a quien se le da seguimiento. El que compró una vez hace dos años no tiene
 * por qué estar hasta arriba.
 */

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Search } from "lucide-react";
import { getClientes } from "@/lib/api";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { HistoryRowSkeleton } from "@/components/shimmer-skeleton";
import { Caja, Encabezado, Tarjeta, Th, Vacio, dinero, fecha } from "@/components/panel";

interface Cliente {
  id: number;
  nombre: string;
  telefono: string;
  email: string;
  viajes: number;
  vendidos: number;
  vendido: number;
  ultimo: string | null;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function ClientesPage() {
  const [clientes, setClientes] = useState<Cliente[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);

  useEffect(() => {
    getClientes().then(setClientes).catch(console.error).finally(() => setCargando(false));
  }, []);

  const q = busqueda.trim().toLowerCase();
  const filtrados = q
    ? clientes.filter((c) =>
        [c.nombre, c.telefono, c.email].some((x) => (x || "").toLowerCase().includes(q))
      )
    : clientes;

  const repetidos = filtrados.filter((c) => c.vendidos > 1).length;

  return (
    <PageTransition>
      <div className="min-h-screen">
        <AnimatedGradient variant="warm" intensity="soft" />
        <Encabezado
          titulo="Clientes"
          detalle={
            cargando
              ? "Cargando..."
              : `${filtrados.length} cliente${filtrados.length !== 1 ? "s" : ""}`
          }
        />

        <div className="p-4 md:p-8">
          {!cargando && clientes.length > 0 && (
            <div className="mb-6 grid grid-cols-2 gap-3 md:max-w-md">
              <Tarjeta etiqueta="Clientes" valor={String(filtrados.length)} />
              <Tarjeta
                etiqueta="Repiten"
                valor={String(repetidos)}
                pie="con más de un viaje vendido"
              />
            </div>
          )}

          <div className="relative mb-6">
            <Search
              className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#bbb]"
              strokeWidth={1.5}
            />
            <input
              type="text"
              placeholder="Buscar por nombre, teléfono o correo..."
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              className="h-10 w-full rounded-xl border border-white/60 bg-white/60 pl-10 pr-4 text-[14px] text-[#0a0a0a] placeholder-[#aaa] outline-none backdrop-blur-xl transition-all duration-200 focus:border-[#635bff]/30 focus:ring-2 focus:ring-[#635bff]/10"
              style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.02)" }}
            />
          </div>

          {cargando ? (
            <Caja>
              {[0, 1, 2, 3, 4].map((i) => (
                <HistoryRowSkeleton key={i} delay={i * 0.04} />
              ))}
            </Caja>
          ) : (
            <Caja>
              <table className="w-full">
                <caption className="sr-only">Clientes de la franquicia</caption>
                <thead>
                  <tr className="border-b border-black/[0.04]">
                    <Th>Cliente</Th>
                    <Th oculta>Teléfono</Th>
                    <Th>Viajes</Th>
                    <Th>Comprado</Th>
                    <Th oculta>Último</Th>
                  </tr>
                </thead>
                <tbody>
                  {filtrados.map((c, i) => (
                    <motion.tr
                      key={c.id}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: Math.min(i, 20) * 0.02, ease }}
                      className="border-b border-black/[0.03] last:border-0"
                    >
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] font-semibold text-[#0a0a0a]">{c.nombre}</p>
                        {c.email ? (
                          <p className="text-[12px] text-[#aaa]">{c.email}</p>
                        ) : null}
                      </td>
                      <td className="hidden px-5 py-3.5 md:table-cell">
                        <p className="text-[13px] tabular-nums text-[#999]">
                          {c.telefono || "—"}
                        </p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] tabular-nums text-[#555]">
                          {c.vendidos}
                          {c.viajes > c.vendidos ? (
                            <span className="text-[12px] text-[#bbb]">
                              {" "}
                              de {c.viajes}
                            </span>
                          ) : null}
                        </p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="text-[14px] tabular-nums text-[#0a0a0a]">
                          {dinero(c.vendido)}
                        </p>
                      </td>
                      <td className="hidden px-5 py-3.5 md:table-cell">
                        <p className="text-[13px] text-[#999]">{fecha(c.ultimo) || "—"}</p>
                      </td>
                    </motion.tr>
                  ))}
                </tbody>
              </table>
              {filtrados.length === 0 && (
                <Vacio
                  texto={clientes.length === 0 ? "Todavía no hay clientes." : "Sin resultados"}
                  pie={
                    clientes.length === 0
                      ? "Se crean solos al registrar un viaje desde WhatsApp."
                      : undefined
                  }
                />
              )}
            </Caja>
          )}
        </div>
      </div>
    </PageTransition>
  );
}
