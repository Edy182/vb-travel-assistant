"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getMetrics } from "@/lib/api";
import { TrendingUp, Users, FileText, Target } from "lucide-react";
import { AnimatedGradient } from "@/components/animated-gradient";
import { PageTransition } from "@/components/page-transition";
import { MetricsCardSkeleton } from "@/components/shimmer-skeleton";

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

  // Stat cards now share a single neutral icon treatment instead of four
  // bright gradients. The number is the hero, the icon is just a label.
  const stats = data
    ? [
        { label: "Conversaciones", value: data.total, icon: Users },
        { label: "Cotizaciones", value: data.quotes_sent, icon: FileText },
        { label: "Reservaciones", value: data.by_status.reservado || 0, icon: Target },
        { label: "Conversión", value: `${data.conversion_rate}%`, icon: TrendingUp },
      ]
    : [];

  const maxDaily = data ? Math.max(...data.daily.map((d) => d.count), 1) : 1;

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="default" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-white/60 px-4 py-4 backdrop-blur-2xl md:top-0 md:px-8 md:py-5"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Métricas</h1>
        <p className="mt-0.5 text-[13px] text-[#888]">Resumen de operación</p>
      </div>

      <div className="p-4 space-y-8 md:p-8" aria-busy={loading}>
        {/* Stat cards */}
        <div
          className="grid grid-cols-2 gap-4 lg:grid-cols-4"
          role={loading ? "status" : undefined}
          aria-label={loading ? "Cargando métricas" : undefined}
        >
          {loading
            ? [0, 1, 2, 3].map((i) => <MetricsCardSkeleton key={i} delay={i * 0.05} />)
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
                      <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-black/[0.06] bg-[#f4f4f5]">
                        <Icon className="h-4 w-4 text-[#444]" strokeWidth={1.75} />
                      </div>
                      <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#888]">{s.label}</p>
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
                // Subtle semantic tints. Color carries meaning here (neutral
                // → progress → success → failure) but the values are muted
                // and the numbers are dark, not white. Premium-data-viz look.
                { key: "nuevo",     label: "Nuevos",     bg: "bg-[#f4f4f5]",  text: "text-[#0a0a0a]", labelText: "text-[#666]" },
                { key: "cotizado",  label: "Cotizados",  bg: "bg-[#eef0ff]",  text: "text-[#0a0a0a]", labelText: "text-[#5b53e8]" },
                { key: "reservado", label: "Reservados", bg: "bg-[#ecfdf5]",  text: "text-[#0a0a0a]", labelText: "text-[#047857]" },
                { key: "perdido",   label: "Perdidos",   bg: "bg-[#fef2f2]",  text: "text-[#0a0a0a]", labelText: "text-[#b91c1c]" },
              ].map((f) => (
                <div
                  key={f.key}
                  role="group"
                  aria-label={`${f.label}: ${data.by_status[f.key] || 0}`}
                  className={`flex flex-1 flex-col items-center justify-center rounded-xl border border-black/[0.04] ${f.bg} py-5`}
                >
                  <span className={`text-[24px] font-bold tracking-[-0.03em] ${f.text}`}>
                    {data.by_status[f.key] || 0}
                  </span>
                  <span className={`mt-1 text-[10px] font-semibold uppercase tracking-[0.1em] ${f.labelText}`}>
                    {f.label}
                  </span>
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
              className="flex items-end justify-start gap-1.5 rounded-2xl border border-white/60 bg-white/60 p-6 backdrop-blur-xl"
              style={{ height: 140, boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {data.daily.map((d) => (
                <div
                  key={d.date}
                  role="img"
                  aria-label={`${d.date}: ${d.count} cotizaciones`}
                  // Fixed-width bars (instead of flex-1) so a single data
                  // point doesn't stretch to fill the container. With one
                  // day you see a single 12px column; with 30 days you see
                  // a real bar chart. Voyage purple feels like a "data"
                  // color rather than the previous censor-block black.
                  className="group relative w-3 shrink-0 rounded-t-md bg-[#635bff] transition-opacity duration-200 hover:opacity-80"
                  style={{
                    height: `${Math.max((d.count / maxDaily) * 100, 3)}%`,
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
                      className="h-full rounded-full bg-[#635bff]"
                      style={{
                        width: `${(d.count / data.top_destinations[0].count) * 100}%`,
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
    </PageTransition>
  );
}
