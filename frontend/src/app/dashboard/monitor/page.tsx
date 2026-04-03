"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getMonitor } from "@/lib/api";
import { Eye, AlertTriangle, MessageSquare, Clock, Shield } from "lucide-react";
import { cn } from "@/lib/utils";

interface ConvoItem {
  session_id: string;
  client_name: string;
  destino: string;
  channel: string;
  stage: string;
  lead_status: string;
  msg_count: number;
  user_msg_count: number;
  flags: Array<{ type: string; label: string; detail: string }>;
  preview: Array<{ role: string; content: string; ts?: string }>;
}

const stageLabels: Record<string, { label: string; color: string }> = {
  en_curso: { label: "En curso", color: "bg-blue-500/10 text-blue-600" },
  esperando_precios: { label: "Esperando", color: "bg-amber-500/10 text-amber-600" },
  necesita_agente: { label: "Necesita agente", color: "bg-red-500/10 text-red-500" },
  cotizado: { label: "Cotizado", color: "bg-emerald-500/10 text-emerald-600" },
};

const ease = [0.23, 1, 0.32, 1] as const;

export default function MonitorPage() {
  const [convos, setConvos] = useState<ConvoItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        setConvos(await getMonitor());
      } catch (e) { console.error(e); }
      finally { setLoading(false); }
    }
    load();
    const interval = setInterval(load, 10000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="min-h-screen">
      {/* Dark emerald/teal gradient for monitor */}
      <div className="pointer-events-none fixed right-[10%] top-[10%] -z-10 h-[500px] w-[500px] rounded-full opacity-12 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #43e97b 0%, #38f9d7 100%)" }} />
      <div className="pointer-events-none fixed bottom-[10%] left-[20%] -z-10 h-[400px] w-[400px] rounded-full opacity-10 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #0cebeb 0%, #20e3b2 50%, #29ffc6 100%)" }} />

      <div
        className="sticky top-0 z-30 border-b border-white/60 px-8 py-5 backdrop-blur-2xl"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Monitor</h1>
            <p className="mt-0.5 text-[13px] text-[#888]">
              {loading ? "Cargando..." : `${convos.length} conversación${convos.length !== 1 ? "es" : ""} activa${convos.length !== 1 ? "s" : ""}`}
            </p>
          </div>
          <div className="flex items-center gap-2.5 rounded-full border border-emerald-200/60 bg-emerald-50/50 px-3 py-1.5">
            <Eye className="h-3.5 w-3.5 text-emerald-600" />
            <span className="text-[11px] font-semibold text-emerald-600">Monitoreo activo</span>
          </div>
        </div>
      </div>

      <div className="p-8 space-y-3">
        {loading && [1, 2, 3, 4].map((i) => (
          <div key={i} className="animate-pulse rounded-2xl border border-white/60 bg-white/50 p-5 backdrop-blur-xl">
            <div className="flex items-center gap-3">
              <div className="h-9 w-9 rounded-full bg-gray-100" />
              <div className="flex-1"><div className="h-3.5 w-28 rounded bg-gray-100" /><div className="mt-1.5 h-3 w-40 rounded bg-gray-50" /></div>
              <div className="h-5 w-16 rounded-full bg-gray-50" />
            </div>
          </div>
        ))}

        {!loading && convos.length === 0 && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center py-32">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl" style={{ background: "linear-gradient(135deg, rgba(67,233,123,0.08) 0%, rgba(56,249,215,0.06) 100%)" }}>
              <Shield className="h-7 w-7 text-emerald-500" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">Todo en orden</h3>
            <p className="mt-1.5 text-[13px] text-[#999]">No hay conversaciones activas</p>
          </motion.div>
        )}

        {convos.map((c, i) => (
          <motion.div
            key={c.session_id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.03, ease }}
          >
            <div
              className={cn(
                "rounded-2xl border bg-white/70 backdrop-blur-xl transition-all duration-200 hover:bg-white/90 hover:shadow-[0_4px_16px_rgba(0,0,0,0.04)]",
                c.flags.length > 0 ? "border-amber-200/40" : "border-white/60"
              )}
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.02)" }}
            >
              <div className="flex items-center gap-4 px-5 py-4">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-emerald-100 to-teal-100 text-[12px] font-bold text-emerald-700">
                  {(c.client_name || "?")[0].toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="text-[14px] font-semibold text-[#0a0a0a]">{c.client_name || "Cliente"}</p>
                    {c.flags.map((f, fi) => (
                      <span key={fi} className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-600">
                        {f.label}
                      </span>
                    ))}
                  </div>
                  <p className="text-[12px] text-[#999]">
                    {c.destino || "Sin destino"} · {c.msg_count} mensajes
                    <span className={cn("ml-2", c.channel === "WhatsApp" ? "text-emerald-500" : "text-gray-400")}>
                      {c.channel}
                    </span>
                  </p>
                </div>
                <span className={cn(
                  "shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                  stageLabels[c.stage]?.color || "bg-gray-100 text-gray-500"
                )}>
                  {stageLabels[c.stage]?.label || c.stage}
                </span>
              </div>

              {/* Preview messages */}
              {c.preview.length > 0 && (
                <div className="border-t border-black/[0.03] px-5 py-3 space-y-1.5">
                  {c.preview.slice(-2).map((m, mi) => (
                    <div key={mi} className="flex gap-2 text-[12px]">
                      <span className={cn("shrink-0 font-semibold", m.role === "user" ? "text-[#635bff]" : "text-[#999]")}>
                        {m.role === "user" ? "Cliente:" : "Bot:"}
                      </span>
                      <span className="truncate text-[#666]">{m.content}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </motion.div>
        ))}
      </div>
    </div>
  );
}
