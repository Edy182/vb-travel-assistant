"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getMetrics } from "@/lib/api";
import { TrendingUp, Users, FileText, Target } from "lucide-react";

interface Metrics {
  total: number;
  by_status: Record<string, number>;
  quotes_sent: number;
  conversion_rate: number;
  top_destinations: Array<{ destino: string; count: number }>;
  daily: Array<{ date: string; count: number }>;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function MetricsPage() {
  const [data, setData] = useState<Metrics | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMetrics().then(setData).catch(console.error).finally(() => setLoading(false));
  }, []);

  const stats = data
    ? [
        { label: "Conversaciones", value: data.total, icon: Users, gradient: "from-[#667eea] to-[#764ba2]" },
        { label: "Cotizaciones", value: data.quotes_sent, icon: FileText, gradient: "from-[#4facfe] to-[#00f2fe]" },
        { label: "Reservaciones", value: data.by_status.reservado || 0, icon: Target, gradient: "from-[#43e97b] to-[#38f9d7]" },
        { label: "Conversión", value: `${data.conversion_rate}%`, icon: TrendingUp, gradient: "from-[#fa709a] to-[#fee140]" },
      ]
    : [];

  const maxDaily = data ? Math.max(...data.daily.map((d) => d.count), 1) : 1;

  return (
    <div className="min-h-screen">
      {/* Cool blue gradient for metrics */}
      <div className="pointer-events-none fixed left-[30%] top-0 -z-10 h-[600px] w-[600px] rounded-full opacity-15 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #4facfe 0%, #00f2fe 100%)" }} />
      <div className="pointer-events-none fixed bottom-0 right-0 -z-10 h-[400px] w-[400px] rounded-full opacity-10 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #667eea 0%, #764ba2 100%)" }} />

      <div
        className="sticky top-0 z-30 border-b border-white/60 px-8 py-5 backdrop-blur-2xl"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Métricas</h1>
        <p className="mt-0.5 text-[13px] text-[#888]">Resumen de operación</p>
      </div>

      <div className="p-8 space-y-8">
        {/* Stat cards */}
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {loading
            ? [1, 2, 3, 4].map((i) => (
                <div key={i} className="animate-pulse rounded-2xl border border-white/60 bg-white/60 p-5 backdrop-blur-xl" style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}>
                  <div className="h-3 w-20 rounded bg-gray-100" />
                  <div className="mt-3 h-8 w-16 rounded bg-gray-100" />
                </div>
              ))
            : stats.map((s, i) => {
                const Icon = s.icon;
                return (
                  <motion.div
                    key={s.label}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: i * 0.06, duration: 0.5, ease }}
                    className="group rounded-2xl border border-white/60 bg-white/70 p-5 backdrop-blur-xl transition-all duration-300 hover:bg-white/90 hover:shadow-[0_8px_30px_rgba(0,0,0,0.06)]"
                    style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)" }}
                  >
                    <div className="flex items-center gap-2.5">
                      <div className={`flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br ${s.gradient} shadow-sm`}>
                        <Icon className="h-4 w-4 text-white" strokeWidth={2} />
                      </div>
                      <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#aaa]">{s.label}</p>
                    </div>
                    <p className="mt-3 text-[28px] font-bold tracking-[-0.03em] text-[#0a0a0a]">{s.value}</p>
                  </motion.div>
                );
              })}
        </div>

        {/* Funnel */}
        {data && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Embudo de ventas</p>
            <div className="flex gap-3">
              {[
                { key: "nuevo", label: "Nuevos", gradient: "from-[#4facfe] to-[#00f2fe]" },
                { key: "cotizado", label: "Cotizados", gradient: "from-[#f6d365] to-[#fda085]" },
                { key: "reservado", label: "Reservados", gradient: "from-[#43e97b] to-[#38f9d7]" },
                { key: "perdido", label: "Perdidos", gradient: "from-[#fa709a] to-[#fee140]" },
              ].map((f) => (
                <div
                  key={f.key}
                  className={`flex flex-1 flex-col items-center justify-center rounded-xl bg-gradient-to-br ${f.gradient} py-5 text-white`}
                  style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.1)" }}
                >
                  <span className="text-[24px] font-bold">{data.by_status[f.key] || 0}</span>
                  <span className="mt-1 text-[10px] font-semibold uppercase tracking-[0.1em] opacity-80">{f.label}</span>
                </div>
              ))}
            </div>
          </motion.div>
        )}

        {/* Daily chart */}
        {data && data.daily.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.3, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Cotizaciones por día</p>
            <div
              className="flex items-end gap-1 rounded-2xl border border-white/60 bg-white/60 p-6 backdrop-blur-xl"
              style={{ height: 180, boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {data.daily.map((d, i) => (
                <div
                  key={d.date}
                  className="group relative flex-1 rounded-t-md transition-colors duration-200"
                  style={{
                    height: `${Math.max((d.count / maxDaily) * 100, 3)}%`,
                    background: "linear-gradient(to top, #635bff, #764ba2)",
                    opacity: 0.7 + (i / data.daily.length) * 0.3,
                  }}
                >
                  <div className="absolute -top-7 left-1/2 hidden -translate-x-1/2 rounded-md bg-[#0a0a0a] px-2 py-1 text-[10px] font-medium text-white group-hover:block">
                    {d.count}
                  </div>
                </div>
              ))}
            </div>
          </motion.div>
        )}

        {/* Top destinations */}
        {data && data.top_destinations.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.4, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Destinos populares</p>
            <div
              className="rounded-2xl border border-white/60 bg-white/60 backdrop-blur-xl"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {data.top_destinations.map((d, i) => (
                <div key={d.destino} className={`flex items-center gap-4 px-5 py-3 ${i < data.top_destinations.length - 1 ? "border-b border-black/[0.03]" : ""}`}>
                  <span className="text-[12px] font-bold text-[#bbb]">{i + 1}</span>
                  <span className="flex-1 text-[13px] font-medium text-[#333]">{d.destino}</span>
                  <span className="text-[13px] font-semibold text-[#0a0a0a]">{d.count}</span>
                  <div className="h-1.5 w-24 overflow-hidden rounded-full bg-black/[0.04]">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${(d.count / data.top_destinations[0].count) * 100}%`,
                        background: "linear-gradient(90deg, #635bff, #764ba2)",
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </div>
    </div>
  );
}
