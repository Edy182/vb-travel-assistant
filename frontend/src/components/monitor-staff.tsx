"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import Link from "next/link";
import { Bot, ShieldAlert } from "lucide-react";
import { getMonitorStaff } from "@/lib/api";
import { cn } from "@/lib/utils";
import { MonitorRowSkeleton } from "@/components/shimmer-skeleton";

/**
 * El monitor del Staff Bot: una entrada por persona de una franquicia que habla con el bot por
 * WhatsApp (Edgar, Gisela, quien se sume). Solo lo ve el administrador: ahí hay nombres de clientes,
 * teléfonos y a veces datos de pasaporte. Solo lee: nada se archiva ni se borra desde aquí.
 *
 * Los «fallos» son las veces que el bot contestó «No estoy seguro», «No lo hice», «No pude…» o «No
 * encontré…»: el número que dice si el bot está entendiendo en el uso real.
 */

export interface ChatStaff {
  tenant_id: number;
  franquicia: string;
  vendedor_id: number;
  nombre: string;
  whatsapp_fin: string;
  mensajes: number;
  mensajes_persona: number;
  fallos: number;
  ultimo: string;
  vista_previa: Array<{ role: string; content: string; ts?: string }>;
}

const ease = [0.23, 1, 0.32, 1] as const;

export function hace(iso: string): string {
  const minutos = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (minutos < 1) return "ahora";
  if (minutos < 60) return `hace ${minutos} min`;
  const horas = Math.round(minutos / 60);
  if (horas < 24) return `hace ${horas} h`;
  return `hace ${Math.round(horas / 24)} d`;
}

export function MonitorStaff() {
  const [chats, setChats] = useState<ChatStaff[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelado = false;
    async function cargar() {
      try {
        const datos = await getMonitorStaff();
        if (!cancelado) {
          setChats(datos);
          setError(null);
        }
      } catch {
        if (!cancelado) setError("No pude cargar las conversaciones del Staff Bot. Solo el administrador las ve.");
      } finally {
        if (!cancelado) setCargando(false);
      }
    }
    cargar();
    const intervalo = setInterval(cargar, 10000);
    return () => {
      cancelado = true;
      clearInterval(intervalo);
    };
  }, []);

  const total = chats.reduce((suma, c) => suma + c.fallos, 0);

  return (
    <div className="space-y-3 p-4 md:p-8" aria-busy={cargando}>
      {!cargando && !error && (
        <p className="text-[13px] text-[#888]">
          {chats.length} persona{chats.length !== 1 ? "s" : ""} · {total} fallo{total !== 1 ? "s" : ""} del bot en total
        </p>
      )}

      {cargando && (
        <div role="status" aria-label="Cargando conversaciones del Staff Bot">
          {[0, 1, 2].map((i) => (
            <div key={i} className="mb-3 last:mb-0">
              <MonitorRowSkeleton delay={i * 0.05} />
            </div>
          ))}
        </div>
      )}

      {error && (
        <div className="flex items-center gap-3 rounded-lg border border-amber-300/60 bg-amber-50/50 px-5 py-4 text-[14px] text-amber-700">
          <ShieldAlert className="h-4 w-4 shrink-0" /> {error}
        </div>
      )}

      {!cargando && !error && chats.length === 0 && (
        <p className="py-24 text-center text-[14px] text-[#999]">Nadie ha hablado con el Staff Bot todavía.</p>
      )}

      {chats.map((c, i) => (
        <motion.div
          key={`${c.tenant_id}-${c.vendedor_id}`}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: i * 0.03, ease }}
        >
          <Link
            href={`/dashboard/monitor/staff/${c.tenant_id}/${c.vendedor_id}`}
            aria-label={`Abrir la conversación de ${c.nombre} (${c.franquicia}) con el Staff Bot, ${c.mensajes} mensajes`}
            className={cn(
              "block rounded-lg border bg-white transition-colors",
              c.fallos > 0 ? "border-amber-300/60 hover:border-amber-400" : "border-[#e5e7eb] hover:border-[#635bff]/30",
            )}
          >
            <div className="flex items-center gap-4 px-5 py-4">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#635bff]/10 text-[#635bff]">
                <Bot className="h-4 w-4" strokeWidth={1.5} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-[15px] font-semibold text-[#0a0a0a]">{c.nombre}</p>
                  <span className="rounded-full bg-black/[0.04] px-2 py-0.5 text-[10px] font-semibold text-[#666]">{c.franquicia}</span>
                  {c.fallos > 0 && (
                    <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-600">
                      {c.fallos} fallo{c.fallos !== 1 ? "s" : ""}
                    </span>
                  )}
                </div>
                <p className="text-[13px] text-[#999]">
                  {c.mensajes} mensajes ({c.mensajes_persona} de la persona) · {c.whatsapp_fin ? `···${c.whatsapp_fin}` : "sin número"} · {hace(c.ultimo)}
                </p>
              </div>
            </div>

            {c.vista_previa.length > 0 && (
              <div className="space-y-1.5 border-t border-black/[0.03] px-5 py-3">
                {c.vista_previa.map((m, mi) => (
                  <div key={mi} className="flex gap-2 text-[13px]">
                    <span className={cn("shrink-0 font-semibold", m.role === "user" ? "text-[#635bff]" : "text-[#999]")}>
                      {m.role === "user" ? c.nombre.split(" ")[0] + ":" : "Bot:"}
                    </span>
                    <span className="truncate text-[#666]">{m.content}</span>
                  </div>
                ))}
              </div>
            )}
          </Link>
        </motion.div>
      ))}
    </div>
  );
}
